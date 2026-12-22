/* Sky: what is overhead, and when. The sky as a round plot on the left, the passes to come on the right. */
(function () {
  'use strict';
  var T = window.DDTTouch, el = T.el, esc = T.esc, DM = window.DM;
  var sky = null, list = null, ui = {}, poll = null, kind = T.store('map.sky') || 'all', key = '';
  var KINDS = [['all', 'All'], ['weather', 'Weather'], ['amateur', 'Amateur'], ['station', 'ISS']];

  // ---------- The plot: north at the top, the horizon round the edge, straight up in the middle ----------

  function xy(az, elv) { var r = 90 * (90 - Math.max(0, elv)) / 90, a = (az - 90) * Math.PI / 180; return [100 + r * Math.cos(a), 100 + r * Math.sin(a)]; }
  function pt(az, elv) { return xy(az, elv).map(function (v) { return v.toFixed(1); }).join(' '); }
  function plot(items, path) {
    var s = '<svg class="mp-sky" viewBox="0 0 200 200" role="img" aria-label="The sky from here"><circle class="mp-dial" cx="100" cy="100" r="90"/><circle class="mp-ring" cx="100" cy="100" r="60"/><circle class="mp-ring" cx="100" cy="100" r="30"/><path class="mp-ring" d="M10 100H190M100 10V190"/>';
    [['N', 100, 7], ['E', 194.5, 100], ['S', 100, 194], ['W', 5.5, 100]].forEach(function (x) { s += '<text class="' + (x[0] === 'N' ? 'mp-north' : '') + '" x="' + x[1] + '" y="' + x[2] + '">' + x[0] + '</text>'; });
    if (path && path.length) {
      s += '<path class="mp-path" d="M' + path.map(function (p) { return pt(p[1], p[2]); }).join('L') + '"/>';
      var n = path.length, a = xy(path[n - 2][1], path[n - 2][2]), b = xy(path[n - 1][1], path[n - 1][2]), turn = Math.atan2(b[1] - a[1], b[0] - a[0]) * 180 / Math.PI;
      var c = xy(path[0][1], path[0][2]);
      s += '<circle class="mp-start" cx="' + c[0].toFixed(1) + '" cy="' + c[1].toFixed(1) + '" r="3.500"/><path class="mp-end" d="M6 0L-4 5V-5z" transform="translate(' + b[0].toFixed(1) + ' ' + b[1].toFixed(1) + ') rotate(' + turn.toFixed(0) + ')"/>';
    }
    var taken = [];
    items.forEach(function (i) {
      var p = xy(i.az, i.el), y = p[1] + 2.5, w = i.name.length * 5.1, side = p[0] > 130 ? -1 : 1, x = 0, free = false;
      // A name goes on the side where it runs into no other. With no such side it is left off; the list has it.
      [side, -side].some(function (s_) {
        var at = p[0] + s_ * 7, l = s_ > 0 ? at : at - w;
        free = l > -4 && l + w < 204 && !taken.some(function (t) { return l < t[1] && l + w > t[0] && Math.abs(y - t[2]) < 7; });
        if (free) { side = s_; x = at; taken.push([l, l + w, y]); }
        return free;
      });
      s += '<g class="mp-' + i.is + '"><circle cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="' + (i.is === 'sun' || i.is === 'moon' ? 6 : 4) + '"/>' + (free ? '<text class="mp-label' + (side > 0 ? '' : ' mp-left') + '" x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '">' + esc(i.name) + '</text>' : '') + '</g>';
    });
    return s + '</svg>';
  }
  function sunMoon(d) {
    var out = [];
    if (d.sun.el > 0) out.push({ is: 'sun', name: 'Sun', az: d.sun.az, el: d.sun.el });
    if (d.moon.el > 0) out.push({ is: 'moon', name: 'Moon', az: d.moon.az, el: d.moon.el });
    return out;
  }

  // ---------- The page ----------

  function height(e) { return e >= 60 ? 'nearly overhead' : e >= 30 ? 'high' : e >= 15 ? 'low' : 'very low'; }
  function lower(t) { return t.charAt(0).toLowerCase() + t.slice(1); }
  function sat(id) { return sky.sats.filter(function (s) { return s.id === id; })[0] || { name: 'Satellite', freqs: [] }; }
  function inKind(p) { return kind === 'all' || sat(p.id).kind === kind; }

  function words() {
    var now = Date.now() / 1000, all = sky.passes.filter(inKind), up = all.filter(function (p) { return p.rise <= now && p.set > now; })[0];
    var next = all.filter(function (p) { return p.rise > now && p.el >= 25; })[0] || all.filter(function (p) { return p.rise > now; })[0];
    if (up) return [sat(up.id).name + ' is up now', 'It sets in ' + T.fmt.dur(up.set - now) + ' to the ' + DM.way(up.az[2]) + '.' + (next ? ' Next good one: ' + sat(next.id).name + ' at ' + T.fmt.time(next.rise) + '.' : '')];
    if (next) return ['Next: ' + sat(next.id).name + ' in ' + T.fmt.dur(next.rise - now), 'It rises at ' + T.fmt.time(next.rise) + ' in the ' + DM.way(next.az[0]) + ', climbs ' + Math.round(next.el) + '\u00b0 (' + height(next.el) + ') and sets in the ' + DM.way(next.az[2]) + '.'];
    return ['No passes to show', sky.error || 'Nothing of this kind comes over in the next two days.'];
  }

  function row(p) {
    if (p.head) return el('div', 'mp-day', esc(p.head));
    var s = sat(p.id), now = Date.now() / 1000, live = p.rise <= now && p.set > now, starred = DM.state.settings.stars.indexOf(p.id) >= 0;
    var b = el('button', 'dt-item dt-two mp-pass' + (live ? ' mp-live' : ''));
    b.type = 'button';
    b.innerHTML = '<span class="mp-time dt-num"><b>' + T.fmt.time(p.rise) + '</b><small>' + (live ? 'now' : T.fmt.dur(p.set - p.rise)) + '</small></span>' +
      '<span class="dt-text"><b>' + esc(s.name) + (starred ? ' <i class="mp-star">' + T.icon('star') + '</i>' : '') + '</b><small>' + esc(DM.shortWay(p.az[0]) + ' to ' + DM.shortWay(p.az[2]) + (s.freqs.length ? '. ' + s.freqs[0][0] + ' MHz ' + lower(s.freqs[0][1]) : '')) + (p.seen ? '. In sight, if the sky is clear' : '') + '</small></span>' +
      '<span class="mp-el"><i style="width:' + Math.round(p.el / 0.9) + '%"></i><b class="dt-num">' + Math.round(p.el) + '\u00b0</b></span><span class="dt-item-go">' + T.icon('next') + '</span>';
    b.onclick = function () { DM.satellite(p.id, p.rise); };
    return b;
  }

  function paint() {
    if (!sky || !list) return;
    var now = Date.now() / 1000, w = words(), out = [], day = '', up = sky.sats.filter(function (s) { return s.now && s.now.el > 0 && (kind === 'all' || s.kind === kind || s.kind === 'fixed'); });
    ui.big.textContent = w[0];
    ui.small.textContent = w[1];
    ui.plot.innerHTML = plot(up.map(function (s) { return { is: s.kind === 'fixed' ? 'fixed' : 'sat', name: s.name.replace(/ \(.*/, ''), az: s.now.az, el: s.now.el }; }).concat(sunMoon(sky)));
    var u = sky.sun, m = sky.moon;
    ui.sun.innerHTML = T.icon('sun') + '<span><b>' + (u.el > 0 ? 'Sun at ' + DM.deg(u.az) + ', ' + Math.round(u.el) + '\u00b0 up' : 'The sun is down') + '</b><small>' + (u.el > 0 ? 'Sets ' + (u.set ? T.fmt.time(u.set) : 'tomorrow') : 'Rises ' + (u.rise ? T.fmt.time(u.rise) : 'later')) + '</small></span>';
    ui.moon.innerHTML = T.icon('moon') + '<span><b>' + m.phase + '</b><small>' + m.lit + ' % lit. ' + (m.el > 0 ? 'Sets ' + (m.set ? T.fmt.time(m.set) : 'later') : 'Rises ' + (m.rise ? T.fmt.time(m.rise) : 'later')) + '</small></span>';
    ui.age.textContent = sky.at ? 'Orbits ' + T.fmt.ago(sky.at) + (now - sky.at > 7 * 86400 ? ', so times may be off by some seconds a day' : '') : '';
    sky.passes.filter(inKind).filter(function (p) { return p.set > now; }).forEach(function (p) {
      var d = DM.day(p.rise);
      if (d !== day) { day = d; if (out.length || d !== 'Today') out.push({ head: d }); }
      out.push(p);
    });
    list.set(out);
  }
  function none() {
    if (!sky) return el('div', 'dt-empty', 'Working out the passes.');
    return DM.f.empty(null, { icon: 'satellite', title: sky.at ? 'No passes of this kind' : 'The orbits are not here yet', text: sky.at ? 'Nothing comes 10 degrees above the horizon in the next two days.' : (sky.error || 'They come from CelesTrak once a day, and then this page works with no internet.'), actions: sky.at ? [] : [{ label: 'Try Again', icon: 'refresh', run: load }] });
  }
  function load() {
    if (!DM.place()) return Promise.resolve();
    return T.api('/api/sky', undefined, { timeout: 25000 }).then(function (r) { var first = !sky || !sky.at; sky = r; if (first) list.redraw(); paint(); })
      .catch(function (e) { if (!sky) { ui.big.textContent = 'The sky did not come up'; ui.small.textContent = e.message; } });
  }

  function build(box) {
    box.classList.add('mp-sky-page');
    ui.need = el('div', 'mp-need');
    ui.main = el('div', 'mp-two');
    box.appendChild(ui.need);
    box.appendChild(ui.main);
    var left = el('div', 'mp-side'), right = el('div', 'mp-side'), says = el('div', 'mp-lead');
    left.appendChild(ui.plot = el('div', 'mp-plot dt-panel'));
    var both = el('div', 'mp-sunmoon');
    both.appendChild(ui.sun = el('div', 'mp-mini'));
    both.appendChild(ui.moon = el('div', 'mp-mini'));
    left.appendChild(both);
    says.appendChild(ui.big = el('h2', '', 'Working out the passes'));
    says.appendChild(ui.small = el('p', 'dt-help'));
    right.appendChild(says);
    right.appendChild(T.segment({ title: 'Kind', value: kind, options: KINDS.map(function (k) { return { value: k[0], label: k[1] }; }), onChange: function (v) { kind = v; T.store('map.sky', v); if (sky) { list.top(); paint(); } } }));
    var holder = el('div', 'dt-panel mp-list');
    right.appendChild(holder);
    right.appendChild(ui.age = el('small', 'mp-age'));
    ui.main.appendChild(left);
    ui.main.appendChild(right);
    list = T.list(holder, [], row, none, { key: function (p) { return p.head || p.id + '-' + p.rise; } });
    DM.onState(function (s) {
      var p = s.place, now = p ? p.lat + ',' + p.lon + ',' + s.settings.stars.join() : '';
      ui.need.hidden = !!p;
      ui.main.hidden = !p;
      if (!p) DM.needPlace(ui.need, 'When a satellite comes over depends on where you are.');
      if (now !== key) { key = now; list.redraw(); if (poll) poll.now(); }
    });
    return { show: function () { if (!poll) poll = T.poll(load, 10000); }, hide: function () { if (poll) poll.stop(); poll = null; } };
  }

  // ---------- One satellite, or one pass of it ----------

  DM.satellite = function (id, rise) {
    var f = DM.f;
    f.open('Satellite', function (body, page) {
      var ui = {}, left = el('div', 'mp-side'), right = el('div', 'mp-side dt-scroll'), got = null, timer = 0;
      body.classList.add('mp-two');
      body.appendChild(left);
      body.appendChild(right);
      left.appendChild(ui.plot = el('div', 'mp-plot dt-panel'));
      right.appendChild(ui.says = el('div', 'mp-lead', '<h2>Working it out</h2><p class="dt-help"></p>'));
      right.appendChild(ui.facts = el('div', 'mp-facts mp-three'));
      var row_ = el('div', 'dt-btns');
      right.appendChild(row_);
      right.appendChild(ui.freqs = el('div', 'mp-freqs'));
      right.appendChild(ui.note = el('p', 'dt-help'));

      function starred() { return DM.state.settings.stars.indexOf(id) >= 0; }
      function buttons() {
        row_.innerHTML = '';
        if (got.track) row_.appendChild(T.button('Show on Map', { icon: 'map', primary: true, run: function () { page.close(); DM.showTrack(got.track); } }));
        if (got.kind !== 'fixed') row_.appendChild(T.button(starred() ? 'Stop Telling Me' : 'Tell Me Before It Comes', { icon: starred() ? 'bell' : 'star', run: function () {
          var stars = DM.state.settings.stars.filter(function (s) { return s !== id; });
          if (stars.length === DM.state.settings.stars.length) stars.push(id);
          T.api('/api/settings', { stars: stars }).then(DM.load).then(function () { buttons(); f.toast(starred() ? 'You will be told 10 minutes before each pass that climbs 20 degrees or more' : 'No more notifications for ' + got.name); }).catch(function (e) { f.toast(e.message, true); });
        } }));
      }
      function draw() {
        if (!got) return;
        var p = got.pass, now = Date.now() / 1000, n = got.now, big, small, live = n && n.el > 0;
        ui.plot.innerHTML = plot(live ? [{ is: 'sat', name: got.name, az: n.az, el: n.el }] : [], got.path);
        if (live) { big = 'Point ' + DM.deg(n.az) + ', ' + Math.round(n.el) + '\u00b0 up'; small = got.kind === 'fixed' ? 'It stays there day and night.' : 'It is ' + DM.dist(n.km) + ' away' + (p ? ' and sets in ' + T.fmt.dur(p.set - now) + '.' : '.'); }
        else if (got.kind === 'fixed') { big = 'Under the horizon'; small = 'This one stays in one spot of the sky, and that spot cannot be seen from here.'; }
        else if (p && p.rise > now) { big = 'Rises in ' + T.fmt.dur(p.rise - now); small = DM.day(p.rise) + ' at ' + T.fmt.time(p.rise) + ', in the ' + DM.way(p.az[0]) + '. ' + got.about; }
        else if (p) { big = 'It has set'; small = got.about; }
        else { big = 'Not up just now'; small = got.about; }
        ui.says.firstChild.textContent = big;
        ui.says.lastChild.textContent = small;
      }
      function fill() {
        var p = got.pass;
        page.title(got.name);
        ui.facts.innerHTML = '';
        if (p) {
          [['Rises', p.rise, p.az[0]], ['Highest', p.peak, p.az[1]], ['Sets', p.set, p.az[2]]].forEach(function (x, i) { ui.facts.appendChild(DM.fact(x[0], T.fmt.time(x[1], true), i === 1 ? Math.round(p.el) + '\u00b0 up, ' + DM.way(x[2]) : DM.deg(x[2]) + ' ' + DM.way(x[2]))); });
        } else if (got.now) {
          ui.facts.appendChild(DM.fact('Distance', DM.dist(got.now.km)));
          ui.facts.appendChild(DM.fact('Height', DM.dist(got.now.high)));
          ui.facts.appendChild(DM.fact('Over', DM.coord(got.now.lat, got.now.lon, 0)));
        }
        ui.freqs.classList.toggle('mp-plain', !got.doppler);
        ui.freqs.innerHTML = '<div class="mp-freq-head"><span>Listen On</span><span>What</span>' + (got.doppler ? '<span>Tune, Rise to Set</span>' : '') + '</div>';
        got.freqs.forEach(function (x, i) {
          var d = got.doppler && got.doppler[i], sh = d ? [x[0] + d[1] / 1000, x[0] + d[2] / 1000].map(function (v) { return v.toFixed(x[0] < 1000 ? 3 : 2); }).join(' to ') : '';
          ui.freqs.appendChild(el('div', '', '<b class="dt-num">' + x[0] + ' MHz</b><span>' + esc(x[1]) + '<small>' + esc([x[2], x[3] ? 'Up on ' + x[3] + ' MHz' : '', x[4]].filter(Boolean).join('. ')) + '</small></span>' + (sh ? '<span class="dt-num">' + esc(sh) + '</span>' : '')));
        });
        ui.note.textContent = (p && p.seen ? 'You can see this one: it is lit by the sun while your sky is dark. ' : '') + (got.doppler ? 'It is heard high as it comes and low as it goes, so tune down during the pass.' : '');
        buttons();
        draw();
      }
      function load() { return T.api('/api/sky/' + id + (rise ? '?rise=' + rise : '')).then(function (r) { var first = !got; got = r; if (first) fill(); else draw(); }).catch(function (e) { if (!got) { ui.says.firstChild.textContent = 'Nothing to show yet'; ui.says.lastChild.textContent = e.message; } }); }
      var poll = T.poll(load, 2000);
      timer = setInterval(draw, 1000);
      return function () { poll.stop(); clearInterval(timer); };
    }, { fill: true });
  };

  DM.pageSky = { id: 'sky', label: 'Sky', icon: 'satellite', build: build, help: { title: 'Sky Help', intro: 'What is overhead, and when to be ready with an antenna.', items: [
    { icon: 'compass', title: 'The round plot', text: 'The sky laid flat like a map: north at the top, east on the right, the horizon round the edge and straight overhead in the middle.' },
    { icon: 'satellite', title: 'A pass', text: 'Tap one for its path, its times to the second and the frequencies to listen on. The higher it climbs, the stronger it is.' },
    { icon: 'star', title: 'Be told', text: 'Star a satellite and this device tells you ten minutes before a good pass.' },
    { icon: 'cloud', title: 'Weather pictures', text: 'The METEOR satellites send pictures on 137.9 MHz as they pass. NOAA 15, 18 and 19 stopped in 2025.' }] } };
})();
