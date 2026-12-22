/* Live: the picture as large as it goes, the focus, and the buttons for a picture, a clip and a time lapse. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, fmt = T.fmt, C = window.Cam, f = C.f;
  var EVERY = [[1, '1 second'], [2, '2 seconds'], [5, '5 seconds'], [10, '10 seconds'], [30, '30 seconds'], [60, '1 minute'], [120, '2 minutes'], [300, '5 minutes'], [900, '15 minutes'], [3600, '1 hour']];

  // The focus, as a bar that remembers its best and a few words.
  C.focusBar = function () {
    var p = el('div', 'cam-focus', '<div class="cam-focus-top"><b></b><span class="dt-num"></span></div><div class="cam-meter"><i></i></div>');
    var b = p.querySelector('b'), n = p.querySelector('span'), i = p.querySelector('i');
    p.show = function (x) {
      p.className = 'cam-focus' + (x.tone ? ' dt-' + x.tone : '');
      if (b.textContent !== x.word) b.textContent = x.word;
      n.textContent = Math.round(x.level * 100) + ' %';
      i.style.width = Math.round(x.level * 100) + '%';
    };
    p.show({ word: 'Looking', level: 0, tone: '' });
    return p;
  };

  // Take a picture of what is in sight, with its scale. Named by the clock: a name can wait, the moment cannot.
  C.snap = function (about) {
    var scale = C.fitting && C.fitting();
    return C.grab().then(function (got) { return C.keep(got, Object.assign({ scale: scale ? { name: scale.name, ppmm: scale.ppmm, rel: scale.rel } : null, camera: C.feed.live.camera ? C.feed.live.camera.title : '' }, about || {})); });
  };

  C.livePage = { id: 'live', label: 'Live', icon: 'camera', build: function (box) {
    var s = C.split(box), bar = C.focusBar(), leave = null, last = null;
    var focus = C.panel('Focus'), rec = C.panel('Recording'), kept = el('button', 'cam-last');
    focus.firstChild.appendChild(T.button('Reset', { cls: 'dt-btn cam-mini', title: 'Reset the Best Focus', run: function () { C.resetFocus(); } }));
    focus.box.appendChild(bar);
    var take = T.button('Take Picture', { icon: 'camera', primary: true, run: function () {
      take.disabled = true;
      C.snap().then(function (doc) { last = doc; showLast(); f.toast('Saved as ' + doc.name, false, { label: 'Name It', run: function () { C.editPicture(doc, function (d) { last = d; showLast(); }); } }); }, C.fail).then(function () { take.disabled = false; });
    } });
    take.classList.add('cam-big');
    var freeze = C.freezeButton();
    var clip = T.button('Record Clip', { icon: 'play', run: function () { start({ kind: 'clip' }); } }), lapse = T.button('Time Lapse', { icon: 'timer', run: lapseSheet });
    var row = el('div', 'dt-btns dt-even'), row2 = el('div', 'dt-btns dt-even');
    row.appendChild(freeze);
    var light = T.button('Adjust', { icon: 'sliders', title: 'Adjust Light, Focus and Exposure', run: function () { T.store('camera.side', 'Focus'); C.controls(); } });
    row.appendChild(light);
    row2.appendChild(clip); row2.appendChild(lapse);
    var words = el('div', 'cam-rec'), stop = T.button('Stop', { icon: 'stop', danger: true, run: function () {
      stop.disabled = true;
      C.api('/record/stop', {}, { timeout: 20000 }).then(C.load, C.fail).then(function () { stop.disabled = false; });
    } });
    rec.box.appendChild(words); rec.box.appendChild(stop);
    rec.hidden = true;
    kept.type = 'button';
    kept.hidden = true;
    kept.onclick = function () { if (last) C.openPicture(last.id); };
    [focus, take, row, rec, row2, kept].forEach(function (n) { s.rail.appendChild(n); });

    function showLast() {
      kept.hidden = !last;
      if (last) kept.innerHTML = '<img alt="" src="' + C.url('/pictures/' + last.id + '/thumb.jpg?v=' + (last.drawn_at || 0)) + '"><span><small>Last picture</small><b>' + esc(last.name) + '</b></span>';
    }
    function start(what) { return C.api('/record', what).then(function () { return C.load(); }, C.fail); }
    function lapseSheet() {
      f.sheet('Time Lapse', function (body, close) {
        var line = el('p', 'dt-lead');
        var g = T.form(body, [
          { id: 'every', label: 'Interval', type: 'select', value: T.store('camera.every') || 10, options: EVERY.map(function (e) { return { value: e[0], label: e[1] }; }), onChange: say },
          { id: 'count', label: 'Number of Pictures', type: 'number', unit: 'pictures', value: 100, min: 2, max: 4000, placeholder: 'Until stopped', help: 'Clear it to record until you stop it.', onChange: say },
          { id: 'name', label: 'Name', placeholder: 'Solder paste drying', max: 80 }], f);
        body.appendChild(line);
        function say() {
          var v = g.values();
          line.textContent = v.count ? 'It takes ' + fmt.dur((v.count - 1) * v.every) + ' and plays for ' + fmt.num(v.count / 10, v.count < 100 ? 1 : 0) + ' seconds.' : 'It goes on until you stop it, or until it is 60 MB large.';
        }
        say();
        body.appendChild(el('p', 'dt-help', 'It goes on when you leave this tool. A notification says when it is done.'));
        var b = T.button('Start', { icon: 'play', primary: true, run: function () { var v = g.values(); T.store('camera.every', v.every); start({ kind: 'lapse', every: v.every, count: v.count || 0, name: v.name }).then(function () { close(); }); } });
        body.appendChild(b);
      });
    }
    function show() {
      var L = C.feed.live, on = L.state === 'on', fz = !!C.feed.frozen, r = C.state.recording;
      take.disabled = !C.feed.last || !(on || fz);
      freeze.show();
      light.disabled = !on;
      clip.disabled = lapse.disabled = !on || !!r;
      rec.hidden = !r; row2.hidden = !!r;
      if (r) {
        rec.querySelector('.dt-label').textContent = r.kind === 'clip' ? 'Clip' : 'Time Lapse';
        words.innerHTML = r.kind === 'clip' ? '<b class="dt-num">' + fmt.num(r.seconds) + ' s</b><span>of ' + r.most + ' s at most, ' + fmt.bytes(r.bytes) + '</span>' :
          '<b class="dt-num">' + r.taken + (r.of ? ' of ' + r.of : '') + '</b><span>' + (r.waiting ? 'Waiting for the camera' : 'Next in ' + fmt.dur(Math.max(0, r.next - Date.now() / 1000))) + ', ' + fmt.bytes(r.bytes) + '</span>';
      }
      if (fz) bar.show({ word: 'Frozen', level: C.focus.level, tone: '' });
      else if (!on) bar.show({ word: 'No picture yet', level: 0, tone: '' });
    }
    C.onLive(function () { if (!box.hidden) show(); });
    return { rail: s.rail, show: function () {
      leave = C.view.mount(s.left);
      C.wantFocus = function (x) { if (!C.feed.frozen) bar.show(x); };
      C.watch(true);
      C.api('/pictures').then(function (d) { last = d.pictures[0] || null; showLast(); }, function () {});
      show();
    }, hide: function () { C.wantFocus = null; if (leave) leave(); C.closeControls(); } };
  }, help: { title: 'Live', intro: 'Look closely, get it sharp, and keep a picture.', items: [
    { icon: 'search', title: 'Zoom', text: 'Pinch or drag the picture. A double tap shows its true size, another one all of it.' },
    { icon: 'target', title: 'Focus', text: 'Turn the microscope\u2019s ring through the sharpest point and back. The bar remembers the best and says when you are there again. It looks at the middle of what is in sight.' },
    { icon: 'sliders', title: 'Picture controls', text: 'The sliders at the top set the light, exposure, focus and colour that the camera offers. Moving one takes it over from the camera\u2019s automatic.' },
    { icon: 'timer', title: 'Clips and time lapse', text: 'A clip is up to a minute. A time lapse goes on by itself when you leave. Both are on the Pictures page.' }] } };
})();
