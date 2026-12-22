/* The Tags page: every tag this device has seen, with the names people gave them, and the log of changes. */
(function () {
  'use strict';
  var T = window.DDTTouch, N = window.NT, S = N.state, f = N.f, el = T.el, esc = T.esc, fmt = T.fmt;

  N.bookPage = {
    id: 'tags', label: 'Tags', icon: 'book',
    help: {
      intro: 'Every tag that was on the reader, and every change made to one.',
      items: [
        { icon: 'pen', title: 'Names', text: 'Give a tag a name and it shows whenever that tag is on the reader. Names are kept here, not on the tag.' },
        { icon: 'copy', title: 'Write it again', text: 'What was on a tag can go on a new one, when the old one is lost or worn out.' },
        { icon: 'download', title: 'Save', text: 'The list and the log as CSV, in Files.' }]
    },
    build: function (box) {
      box.classList.add('nt-book');
      var view = T.store('nfc.book') || 'seen', find = '', items = [], bar = el('div', 'dt-row'), panel = el('section', 'dt-panel'), hold = el('div', 'dt-panel-body nt-flush'), list;
      bar.appendChild(T.segment({ title: 'Show', value: view, options: [{ value: 'seen', label: 'Tags Seen' }, { value: 'log', label: 'Changes' }], onChange: function (v) { view = v; T.store('nfc.book', v); make(); load(); } }));
      var search = T.search({ placeholder: 'Name, number or content', run: function (t) { find = t; show(); } });
      search.classList.add('dt-grow');
      bar.appendChild(search);
      panel.appendChild(hold); box.appendChild(bar); box.appendChild(panel);
      function show() {
        var some = items.filter(function (x) { return !find || (x.uid + ' ' + x.uid.replace(/:/g, '') + ' ' + (x.name || '') + ' ' + x.what + ' ' + x.kind + ' ' + (x.says || '')).toLowerCase().indexOf(find) >= 0; });
        list.set(some);
      }
      function make() {
        items = [];
        hold.innerHTML = '';
        list = T.list(hold, [], view === 'seen' ? function (t) {
          return T.item({ icon: t.icon, title: t.name || t.what || t.kind, text: [t.name ? t.what : '', t.kind, t.uid].filter(Boolean).join(', '), value: fmt.ago(t.last), run: function () { open(t); },
            hold: function (at) { T.menu(at.target, [{ head: t.name || t.uid }, { label: 'Rename', icon: 'pen', run: function () { N.rename(t.uid, t.name, load); } }, { label: 'Forget', icon: 'trash', danger: true, run: function () { forget(t); } }], at); } });
        } : function (h) {
          var ok = h.result === 'passed', names = ok ? { write: 'Written', copy: 'Copied', erase: 'Erased', lock: 'Locked', password: 'Password set', clear: 'Password removed', stack: 'Stack' } :
            { write: 'Not written', copy: 'Not copied', erase: 'Not erased', lock: 'Not locked', password: 'Password not set', clear: 'Password not removed', stack: h.result === 'skipped' ? 'Stack, left alone' : 'Stack, failed' };
          return T.item({ icon: ok ? 'check' : h.result === 'skipped' ? 'minus' : 'x', tone: ok ? 'ok' : h.result === 'failed' ? 'bad' : '', title: names[h.action] + (h.what ? ': ' + h.what : ''), text: (h.says ? h.says + ' ' : '') + h.kind + ', ' + h.uid, value: fmt.date(h.at) });
        }, function () {
          if (find) return el('div', 'dt-empty', '<b>Nothing found</b><span>' + esc('No tag here has that in its name, number or content.') + '</span>');
          return f.empty(null, view === 'seen' ? { icon: 'tag', title: 'No tag has been read yet', text: 'Hold one to the reader, and it is listed here.', actions: [{ label: 'Read a Tag', icon: 'tap', run: function () { N.pages.show('read'); } }] } :
            { icon: 'pen', title: 'No tag has been changed yet', text: 'What you write, erase and lock is listed here.', actions: [{ label: 'Write a Tag', icon: 'pen', run: function () { N.pages.show('write'); } }] });
        }, { key: function (x) { return x.id || x.uid; } });
      }
      function load() { var v = view; return N.get(v === 'seen' ? '/tags' : '/log').then(function (r) { if (v !== view) return; items = r.items; show(); }, N.fail); }
      function forget(t, then) {
        f.ask('Forget This Tag', 'Its name and what was on it are removed from this device. The tag itself is not changed.', 'Forget', true).then(function (y) { if (y) N.post('/tags/forget', { uid: t.uid }).then(function () { if (then) then(); load(); }).catch(N.fail); });
      }
      function open(t) {
        f.open(t.name || t.what || t.kind, function (body, page) {
          var here = S.tag && S.tag.here && S.tag.uid === t.uid;
          var row = el('div', 'dt-btns');
          if (t.kept) row.appendChild(T.button('Write This to a Tag', { icon: 'copy', primary: true, run: function () { N.begin('write', { from: t.uid }); } }));
          row.appendChild(T.button('Rename', { icon: 'pen', run: function () { N.rename(t.uid, t.name, function () { page.close(); load(); }); } }));
          row.appendChild(T.button('Forget', { icon: 'trash', run: function () { forget(t, page.close); } }));
          body.appendChild(N.panel('What Was on It', el('p', 'dt-lead', esc(t.what || 'Nothing'))));
          body.appendChild(row);
          body.appendChild(N.panel('The Tag', el('div', 'nt-facts', N.fact('Name', t.name || 'None') + N.fact('Kind', t.kind) + N.fact('Number (UID)', t.uid) + N.fact('Now', here ? 'On the reader' : 'Not here') + N.fact('First Seen', fmt.date(t.first)) + N.fact('Last Seen', fmt.date(t.last)) + N.fact('Times Seen', t.times))));
          if (!t.kept && t.state === 'content') body.appendChild(el('p', 'dt-help', 'What was on it is not kept here, because there is a password in it. Copy it from the tag itself.'));
        });
      }
      make();
      return { show: function () {
        load();
        f.setTools([{ icon: 'download', label: 'Save as CSV', run: function () {
          fetch(N.api + (view === 'seen' ? '/tags.csv' : '/log.csv')).then(function (r) { return r.blob(); }).then(function (d) { T.save(view === 'seen' ? 'tags.csv' : 'tag-changes.csv', d); f.toast('Saved to Files'); }, function () { f.toast('It could not be saved.', true); });
        } }, { icon: 'more', label: 'More', menu: N.more }]);
      } };
    }
  };
})();
