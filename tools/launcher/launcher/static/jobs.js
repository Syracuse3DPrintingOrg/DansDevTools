// Job folders: what the tools saved about one board or one repair, under one name, with notes and a report.
// Files stay in Files; a job points at them. The job that collects gets whatever is saved next, from any tool.
(function () {
  'use strict';

  var T = window.DDTTouch, L = window.Launcher, S = L.state, f = L.f, el = T.el, esc = T.esc, fmt = T.fmt, api = T.api;
  function oops(err) { f.toast(err.message, true); }
  function many(n) { return n + (n === 1 ? ' file' : ' files'); }
  function elsewhere() { return el('p', 'dt-help', 'You are looking from another computer. Jobs are changed on the device\u2019s own screen. The report and the files can be downloaded here.'); }

  L.setJob = function (job) { S.job = job || null; if (L.jobChanged) L.jobChanged(); };
  function collect(id) { return api('/api/jobs/collect', { id: id }).then(function (d) { L.setJob(d.current); return d; }); }

  // ---------- All jobs ----------

  function start(done) {
    f.sheet('New Job', function (body, close) {
      body.appendChild(el('p', 'dt-help', 'From now on, whatever you save in any tool goes into this job, until you stop it or start another.'));
      var g = T.form(body, [{ id: 'name', label: 'Name', required: true, max: 80, placeholder: 'Amplifier, left channel dead' }, { id: 'notes', label: 'Notes', type: 'area', max: 4000, help: 'What is wrong, whose it is, what was tried. It can be written later.' }], f);
      body.appendChild(T.button('Start the Job', { icon: 'plus', primary: true, run: function () {
        if (!g.check()) return;
        api('/api/jobs', g.values()).then(function (job) { L.setJob({ id: job.id, name: job.name }); close(); done(job); }, oops);
      } }));
    });
  }

  L.jobs = function () {
    f.open('Jobs', function (body, page) {
      if (!S.local) body.appendChild(elsewhere());
      var box = el('div', 'lx-files'), list;
      body.appendChild(box);
      list = T.list(box, [], function (j) {
        return T.item({ icon: j.current ? 'check' : 'toolbox', tone: j.current ? 'ok' : '', title: j.name, text: many(j.count) + ', changed ' + fmt.ago(j.changed) + (j.notes ? '. ' + j.notes : ''),
          chip: j.current ? 'Collecting' : '', chipTone: 'ok', run: function () { L.job(j.id); } });
      }, function () {
        return f.empty(null, { icon: 'toolbox', title: 'No jobs yet', text: 'A job gathers what the tools save about one board or one repair: heat pictures, traces, photos, tables. Then it makes one report of them.',
          action: S.local ? { label: 'New Job', icon: 'plus', run: function () { start(function (j) { L.job(j.id); }); } } : null });
      }, { key: function (j) { return j.id; } });
      if (S.local) page.tools([{ icon: 'plus', label: 'New Job', text: 'New Job', run: function () { start(function (j) { L.job(j.id); }); } }]);
      var p = T.poll(function () { return api('/api/jobs').then(function (d) { L.setJob(d.current); list.set(d.jobs); }, oops); }, 4000);
      return p.stop;
    }, { fill: true });
  };

  // ---------- One job ----------

  var opened = null;          // the job's page that is open: a card at the top may lead to it again and again
  L.job = function (id) {
    if (opened) opened.close();
    f.open('Job', function (body, page) {
      opened = page;
      body.classList.add('lx-job');
      var job = null, side = el('div', 'lx-job-side'), box = el('div', 'lx-files'), list, drawn = '';
      body.appendChild(side);
      body.appendChild(box);
      list = T.list(box, [], row, function () {
        return f.empty(null, { icon: 'folder', title: 'Nothing in it yet', text: job && job.current ? 'Open any tool and save something to Files: a picture, a trace, a table. It shows here.' : 'Tap Collect Here, then save something in any tool. Or add files that are saved already.',
          action: S.local ? { label: 'Add Files', icon: 'plus', run: add } : null });
      }, { key: function (i) { return i.file; } });

      function take(j) { job = j; page.title(j.name); draw(); list.set(j.items); return j; }
      function read() { return api('/api/jobs/' + id).then(take); }
      function change(what) { return api('/api/jobs/' + id + '/files', what).then(take, oops); }

      function row(i) {
        var r = T.item({ icon: { 'text/csv': 'chart', 'application/json': 'list' }[i.type] || 'file', title: i.caption || i.file, text: (i.title ? i.title + ', ' : '') + fmt.date(i.time) + (i.caption ? '. ' + i.file : ''), run: function () { L.viewFile(i); }, hold: function (at) { menu(i, at); },
          more: false, end: S.local ? T.button('', { icon: 'more', title: 'More', run: function (ev) { ev.stopPropagation(); menu(i, { target: ev.currentTarget }); } }) : null });
        if (i.picture) {
          var img = el('img', 'lx-thumb'), icon = r.querySelector('.dt-item-icon');
          img.alt = ''; img.loading = 'lazy'; img.src = '/api/files/' + encodeURIComponent(i.file) + '/thumb?t=' + Math.round(i.time);
          img.onerror = function () { img.replaceWith(icon); };
          icon.replaceWith(img);
        }
        return r;
      }
      function menu(i, at) {
        if (!S.local) return;
        var n = job.items.map(function (x) { return x.file; }).indexOf(i.file);
        T.menu(at.target, [{ head: i.file }, { label: i.caption ? 'Change the Caption' : 'Write a Caption', icon: 'pen', note: 'Printed under it in the report', run: function () {
          f.prompt('Caption', { label: 'Caption', type: 'area', value: i.caption, max: 400, required: false }).then(function (v) { if (v !== null) change({ file: i.file, do: 'caption', caption: v }); });
        } }, { label: 'Move Up', icon: 'up', disabled: n < 1, run: function () { change({ file: i.file, do: 'up' }); } }, { label: 'Move Down', icon: 'down', disabled: n < 0 || n > job.items.length - 2, run: function () { change({ file: i.file, do: 'down' }); } },
        { line: true }, { label: 'Take It Out of the Job', icon: 'x', note: 'It stays in Files', run: function () { change({ file: i.file, do: 'remove' }); } }], at);
      }

      function draw() {
        var now = JSON.stringify([job.current, job.notes, job.made, job.items.length, S.local]);
        if (now === drawn) return;
        drawn = now;
        side.innerHTML = '';
        side.appendChild(el('p', 'lx-job-says', '<b>' + (job.current ? 'Collecting' : 'Not collecting') + '</b><span>' + (job.current ? 'What you save in any tool goes in here.' : 'What you save goes to Files only.') + '</span>'));
        if (S.local) side.appendChild(job.current ? T.button('Stop Collecting', { icon: 'pause', run: function () { collect('').then(read).catch(oops); } }) : T.button('Collect Here', { icon: 'play', primary: true, run: function () { collect(id).then(read).catch(oops); } }));
        var notes = el('section', 'dt-panel lx-job-notes', '<div class="dt-panel-head"><span class="dt-label">Notes</span></div><div class="dt-panel-body dt-scroll"></div>');
        if (S.local) notes.firstChild.appendChild(T.button(job.notes ? 'Edit' : 'Write', { icon: 'pen', run: function () {
          f.prompt('Notes', { label: 'Notes', type: 'area', value: job.notes, max: 4000, required: false }).then(function (v) { if (v !== null) api('/api/jobs/' + id, { notes: v }).then(take, oops); });
        } }));
        var text = el('p', job.notes ? 'lx-notes' : 'dt-help');
        text.textContent = job.notes || 'What was wrong, what you found, what you did.';
        notes.lastChild.appendChild(text);
        side.appendChild(notes);
        side.appendChild(T.button('Make a Report', { icon: 'file', primary: !S.local || job.current, disabled: !job.items.length && !job.notes, run: makeReport }));
        page.tools([S.local ? { icon: 'plus', label: 'Add Files', text: 'Add Files', run: add } : { icon: 'download', label: 'Download All', text: 'Download', run: function () { get('/files.zip'); } },
          { icon: 'more', label: 'More', menu: function () {
            return [{ label: 'Rename', icon: 'pen', disabled: !S.local, run: function () { f.prompt('Rename', { label: 'Name', value: job.name, max: 80 }).then(function (v) { if (v) api('/api/jobs/' + id, { name: v }).then(function (j) { if (j.current) L.setJob({ id: j.id, name: j.name }); take(j); }, oops); }); } },
              { label: 'Copy to USB Stick', icon: 'usb', note: 'The files and a fresh report', disabled: !S.local || !job.items.length, run: toStick },
              { label: 'Delete the Job', icon: 'trash', danger: true, note: 'Its files stay in Files', disabled: !S.local, run: function () {
                f.ask('Delete the Job', 'Delete ' + job.name + ' with its notes and captions? Its ' + many(job.items.length) + ' stay in Files.', 'Delete', true).then(function (y) { if (y) api('/api/jobs/' + id, { delete: true }).then(function () { if (S.job && S.job.id === id) L.setJob(null); page.close(); f.toast('Job deleted'); }, oops); });
              } }];
          } }]);
      }
      function get(path) { var a = el('a'); a.href = '/api/jobs/' + id + path; a.download = ''; a.click(); }

      function makeReport() {
        f.sheet('Make a Report', function (b, close) {
          b.appendChild(el('p', 'dt-lead', 'The notes, then every picture with its caption, and what is in each table. In the order of the list.'));
          var g = T.form(b, [{ id: 'format', label: 'As', type: 'segment', value: T.store('job.format') || 'pdf', options: [{ value: 'pdf', label: 'PDF' }, { value: 'html', label: 'Web Page' }] },
            { id: 'paper', label: 'Paper', type: 'segment', value: T.store('job.paper') || 'letter', options: [{ value: 'letter', label: 'Letter' }, { value: 'a4', label: 'A4' }], when: function (v) { return v.format === 'pdf'; } }], f);
          var go = T.button(S.local ? 'Save It to Files' : 'Download It', { icon: 'file', primary: true, run: function () {
            var v = g.values();
            T.store('job.format', v.format); T.store('job.paper', v.paper);
            if (!S.local) { get('/report.' + v.format + '?paper=' + v.paper); close(); return; }
            go.disabled = true;
            api('/api/jobs/' + id + '/report', { format: v.format, paper: v.paper }, { timeout: 120000 }).then(function (d) {
              close();
              f.toast(d.name + ' is in Files', false, { label: 'To a USB Stick', run: function () { L.copyFiles([d.name]); } });
            }, function (e) { go.disabled = false; oops(e); });
          } });
          b.appendChild(go);
        });
      }
      function toStick() {
        f.toast('Making the report');
        api('/api/jobs/' + id + '/report', { format: 'pdf', paper: T.store('job.paper') || 'letter' }, { timeout: 120000 }).then(function (d) { L.copyFiles([d.name].concat(job.items.map(function (i) { return i.file; })).slice(0, 200)); }, oops);
      }
      function add() {
        f.sheet('Add Files', function (b, close) {
          api('/api/files').then(function (d) {
            var here = {}, picked = {}, rows, all;
            job.items.forEach(function (i) { here[i.file] = true; });
            all = d.files.filter(function (x) { return !here[x.name]; });
            if (!all.length) { f.empty(b, { icon: 'folder', title: 'No more files', text: 'Everything in Files is in this job already. Save something in a tool first.' }); return; }
            var go = T.button('Add', { icon: 'check', primary: true, disabled: true, run: function () { go.disabled = true; change({ add: Object.keys(picked) }).then(close); } });
            b.appendChild(go);
            rows = T.list(b.appendChild(el('div')), all, function (x) {
              var on = !!picked[x.name];
              return T.item({ icon: on ? 'check' : 'file', tone: on ? 'ok' : '', title: x.name, text: fmt.bytes(x.size) + ', ' + fmt.ago(x.time) + (x.jobs.length ? '. In ' + x.jobs.join(', ') : ''), more: false, run: function () {
                if (on) delete picked[x.name]; else picked[x.name] = true;
                var n = Object.keys(picked).length;
                go.disabled = !n; go.lastChild.textContent = n ? 'Add ' + many(n) : 'Add';
                rows.redraw();
              } });
            }, '', { key: function (x) { return x.name; } });
          }, oops);
        }, true);
      }

      var p = T.poll(function () { return read().catch(function (e) { if (e.status === 400) page.close(); oops(e); }); }, 4000);
      return function () { p.stop(); if (opened === page) opened = null; };
    }, { fill: true });
  };
})();
