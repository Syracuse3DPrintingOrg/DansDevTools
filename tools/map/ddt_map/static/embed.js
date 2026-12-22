/* The Map tool's map, for its own screen and for any other tool's page.

     <script src="http://<this device>:8840/static/embed.js"></script>
     DDTMap.create(box, { place: {lat: 40, lon: -100}, points: featureCollection,
                          onTap: function (point) {} }).then(function (m) { m.points(more); });

   box is an element with a size. Everything else (MapLibre GL JS, the tiles, the
   lettering) is loaded from where this script came from, so a page needs nothing
   but the one line. The README has every option.

   The map is drawn in the page's own UIBroker colours, light or dark, and draws
   itself again when they change. The base map is OpenStreetMap by way of
   Protomaps (ODbL): the credit along the bottom has to stay.

   m.map is the MapLibre map itself. */
(function () {
  'use strict';
  if (window.DDTMap) return;

  var HERE = (document.currentScript && document.currentScript.src || location.href).replace(/\/static\/[^/]*$/, '');
  var V = ((document.currentScript && document.currentScript.src || '').split('?')[1] || '');
  var CREDIT = '\u00a9 OpenStreetMap contributors, Protomaps';
  var OVERVIEW = 3;        // the world to this zoom comes with the tool
  var ready = null, gl = null, files = {}, serial = 0;

  function script(src) {
    return new Promise(function (ok, no) {
      var s = document.createElement('script');
      s.src = src;
      s.onload = ok;
      s.onerror = function () { no(new Error('The map could not be loaded.')); };
      document.head.appendChild(s);
    });
  }

  // The library, once for a page. import() rather than a module script, so that this file stays a plain one.
  function library() {
    if (!ready) {
      var css = document.createElement('link');
      css.rel = 'stylesheet';
      css.href = HERE + '/static/vendor/maplibre-gl.css?' + V;
      document.head.insertBefore(css, document.head.firstChild);
      ready = Promise.all([import(HERE + '/static/vendor/maplibre-gl.mjs'), window.pmtiles ? null : script(HERE + '/static/vendor/pmtiles.js?' + V)]).then(function (got) {
        gl = got[0];
        gl.addProtocol('ddtmap', tile);
        return gl;
      });
      ready.catch(function () { ready = null; });
    }
    return ready;
  }

  // ddtmap://<files>/<z>/<x>/<y>. Low zooms come from the world that ships with the tool and the rest from the
  // area kept on the device. A tile neither has is an error, which has MapLibre go on showing the one above it.
  function tile(params, abort) {
    var p = /^ddtmap:\/\/(\w+)\/(\d+)\/(\d+)\/(\d+)$/.exec(params.url), f = p && files[p[1]];
    if (!f) return Promise.reject(new Error('no such map'));
    var from = +p[2] <= OVERVIEW ? f.world : f.area;
    if (!from) return Promise.reject(new Error('no tile'));
    return from.getZxy(+p[2], +p[3], +p[4], abort.signal).then(function (got) {
      if (!got) throw new Error('no tile');
      return { data: got.data };
    });
  }

  // ---------- Colours ----------

  var dot = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  // A theme's colours may be written as oklch(), which MapLibre does not read, so each is painted and looked at.
  function rgb(text, or) {
    dot.canvas.width = dot.canvas.height = 1;
    dot.fillStyle = '#000';
    dot.fillStyle = or;
    if (text) dot.fillStyle = text;
    dot.fillRect(0, 0, 1, 1);
    return Array.prototype.slice.call(dot.getImageData(0, 0, 1, 1).data, 0, 3);
  }
  function css(c, alpha) { return 'rgba(' + c.map(Math.round).join(',') + ',' + (alpha == null ? 1 : alpha) + ')'; }
  function mix(a, b, t) { return a.map(function (v, i) { return v + (b[i] - v) * t; }); }

  function palette(box) {
    var s = getComputedStyle(box);
    function token(name, or) { return rgb(s.getPropertyValue('--' + name).trim(), or); }
    var c = {
      bg: token('background', '#14171c'), fg: token('foreground', '#e8eaed'), card: token('card', '#1b1f26'), primary: token('primary', '#4c8dff'),
      info: token('info', '#4aa3ff'), ok: token('success', '#3fb950'), warn: token('warning', '#d29922'), bad: token('destructive', '#e5534b'), heat: token('heat', '#f0883e')
    };
    c.dark = (c.bg[0] + c.bg[1] + c.bg[2]) < 380;
    c.land = mix(c.bg, c.fg, c.dark ? 0.065 : 0.05);
    c.water = mix(mix(c.bg, c.info, c.dark ? 0.3 : 0.32), c.dark ? [0, 0, 0] : [255, 255, 255], c.dark ? 0.3 : 0.25);
    c.green = mix(c.land, c.ok, c.dark ? 0.11 : 0.16);
    c.built = mix(c.land, c.fg, c.dark ? 0.06 : 0.07);
    c.minor = mix(c.land, c.dark ? c.fg : [255, 255, 255], c.dark ? 0.12 : 0.85);
    c.major = mix(c.land, c.dark ? c.fg : [255, 255, 255], c.dark ? 0.24 : 1);
    c.fast = mix(c.land, c.warn, c.dark ? 0.42 : 0.55);
    c.edge = mix(c.land, c.fg, c.dark ? 0 : 0.22);
    c.line = mix(c.land, c.fg, 0.4);
    c.text = mix(c.bg, c.fg, 0.82);
    c.soft = mix(c.bg, c.fg, 0.6);
    c.halo = mix(c.land, c.bg, 0.5);
    c.tone = { ok: c.ok, warn: c.warn, bad: c.bad, heat: c.heat, power: c.info, '': mix(c.land, c.fg, 0.55) };
    c.css = css;
    c.mix = mix;
    return c;
  }

  // ---------- The style ----------

  // Kept short on purpose: every layer here is drawn on every frame, on the GPU of a Raspberry Pi.
  function style(key, top, c) {
    function width(a) { return ['interpolate', ['exponential', 1.6], ['zoom']].concat(a); }
    function is(kind) { return ['==', ['get', 'kind'], kind]; }
    function among(list) { return ['in', ['get', 'kind'], ['literal', list]]; }
    var name = ['coalesce', ['get', 'name:en'], ['get', 'name']], regular = ['regular'], medium = ['medium'];
    function words(size, colour, halo) {
      return { layout: { 'text-font': regular, 'text-field': name, 'text-size': size, 'text-max-width': 8 }, paint: { 'text-color': css(colour || c.text), 'text-halo-color': css(c.halo, 0.9), 'text-halo-width': halo || 1.4 } };
    }
    function layer(id, type, from, more) {
      var l = { id: id, type: type };
      if (from) { l.source = 'base'; l['source-layer'] = from; }
      return Object.assign(l, more);
    }
    return {
      version: 8, name: 'DDT Map', glyphs: HERE + '/static/fonts/{fontstack}/{range}.pbf',
      sources: { base: { type: 'vector', tiles: ['ddtmap://' + key + '/{z}/{x}/{y}'], minzoom: 0, maxzoom: top } },
      layers: [
        layer('land', 'background', null, { paint: { 'background-color': css(c.land) } }),
        layer('green-far', 'fill', 'landcover', { maxzoom: 7, filter: among(['forest', 'grassland', 'scrub']), paint: { 'fill-color': css(c.green, 0.6), 'fill-antialias': false } }),
        layer('green', 'fill', 'landuse', { minzoom: 6, filter: among(['park', 'forest', 'wood', 'nature_reserve', 'national_park', 'golf_course', 'cemetery', 'protected_area']), paint: { 'fill-color': css(c.green), 'fill-antialias': false } }),
        layer('airfield', 'fill', 'landuse', { minzoom: 9, filter: among(['aerodrome', 'airfield', 'military', 'industrial']), paint: { 'fill-color': css(c.built), 'fill-antialias': false } }),
        layer('water', 'fill', 'water', { filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': css(c.water), 'fill-antialias': false } }),
        layer('streams', 'line', 'water', { minzoom: 8, filter: among(['river', 'canal', 'stream']), paint: { 'line-color': css(c.water), 'line-width': width([8, 0.6, 14, 2.4, 18, 8]) } }),
        layer('buildings', 'fill', 'buildings', { minzoom: 14, filter: is('building'), paint: { 'fill-color': css(c.built), 'fill-antialias': false } }),
        layer('borders', 'line', 'boundaries', { filter: among(['country', 'region']), paint: { 'line-color': css(c.line, 0.75), 'line-width': ['match', ['get', 'kind'], 'country', 1.6, 0.9], 'line-dasharray': [4, 2] } }),
        layer('counties', 'line', 'boundaries', { minzoom: 8, filter: is('county'), paint: { 'line-color': css(c.line, 0.4), 'line-width': 0.8, 'line-dasharray': [2, 2] } }),
        layer('paths', 'line', 'roads', { minzoom: 14, filter: is('path'), paint: { 'line-color': css(c.minor), 'line-width': width([14, 0.6, 18, 3]), 'line-dasharray': [2, 1.5] } }),
        layer('rails', 'line', 'roads', { minzoom: 10, filter: is('rail'), paint: { 'line-color': css(c.line, 0.6), 'line-width': width([10, 0.5, 16, 2]), 'line-dasharray': [5, 2] } }),
        layer('runways', 'line', 'roads', { minzoom: 10, filter: is('aeroway'), paint: { 'line-color': css(c.major), 'line-width': width([10, 1, 14, 8, 17, 40]) } }),
        layer('streets', 'line', 'roads', { minzoom: 12, filter: is('minor_road'), layout: { 'line-cap': 'round' }, paint: { 'line-color': css(c.minor), 'line-width': width([12, 0.6, 15, 3, 18, 16]) } }),
        layer('road-edges', 'line', 'roads', { minzoom: 7, filter: among(['major_road', 'highway']), paint: { 'line-color': css(c.edge), 'line-width': width([7, 1.6, 12, 4, 15, 9, 18, 30]) } }),
        layer('roads', 'line', 'roads', { minzoom: 7, filter: is('major_road'), layout: { 'line-cap': 'round' }, paint: { 'line-color': css(c.major), 'line-width': width([7, 0.5, 12, 2.2, 15, 6, 18, 24]) } }),
        layer('highways', 'line', 'roads', { filter: is('highway'), layout: { 'line-cap': 'round' }, paint: { 'line-color': css(c.fast), 'line-width': width([4, 0.6, 8, 1.6, 12, 3.2, 15, 7, 18, 28]) } }),
        layer('road-names', 'symbol', 'roads', { minzoom: 13, filter: ['all', among(['major_road', 'minor_road']), ['has', 'name']], layout: { 'symbol-placement': 'line', 'symbol-spacing': 420, 'text-font': regular, 'text-field': name, 'text-size': 12 }, paint: { 'text-color': css(c.soft), 'text-halo-color': css(c.halo, 0.9), 'text-halo-width': 1.4 } }),
        layer('road-numbers', 'symbol', 'roads', { minzoom: 8, filter: ['all', is('highway'), ['has', 'shield_text']], layout: { 'symbol-placement': 'line', 'symbol-spacing': 520, 'text-font': medium, 'text-field': ['get', 'shield_text'], 'text-size': 11, 'text-rotation-alignment': 'viewport' }, paint: { 'text-color': css(mix(c.fast, c.fg, 0.6)), 'text-halo-color': css(c.halo, 0.95), 'text-halo-width': 2 } }),
        layer('water-names', 'symbol', 'water', Object.assign({ minzoom: 8, filter: ['all', ['has', 'name'], ['==', ['geometry-type'], 'Point']] }, words(12, mix(c.water, c.fg, 0.55)))),
        layer('peaks', 'symbol', 'pois', Object.assign({ minzoom: 11, filter: among(['peak', 'aerodrome']) }, words(11.5, c.soft))),
        layer('hoods', 'symbol', 'places', Object.assign({ minzoom: 12, filter: is('neighbourhood') }, words(12.5, c.soft))),
        layer('towns', 'symbol', 'places', { filter: is('locality'), layout: { 'text-font': medium, 'text-field': name, 'text-max-width': 8, 'symbol-sort-key': ['-', 0, ['to-number', ['get', 'population_rank'], 0]], 'text-size': ['interpolate', ['linear'], ['zoom'], 4, ['+', 9, ['*', 0.3, ['to-number', ['get', 'population_rank'], 0]]], 11, ['+', 10, ['*', 0.75, ['to-number', ['get', 'population_rank'], 0]]]] }, paint: { 'text-color': css(c.text), 'text-halo-color': css(c.halo, 0.9), 'text-halo-width': 1.5 } }),
        layer('states', 'symbol', 'places', { maxzoom: 7, filter: is('region'), layout: { 'text-font': regular, 'text-field': name, 'text-size': 13, 'text-letter-spacing': 0.08 }, paint: { 'text-color': css(c.soft), 'text-halo-color': css(c.halo, 0.9), 'text-halo-width': 1.4 } }),
        layer('countries', 'symbol', 'places', { maxzoom: 5, filter: is('country'), layout: { 'text-font': medium, 'text-field': name, 'text-size': 14, 'text-max-width': 6 }, paint: { 'text-color': css(c.text), 'text-halo-color': css(c.halo, 0.9), 'text-halo-width': 1.5 } })
      ]
    };
  }

  // ---------- Shapes and pictures ----------

  function rad(d) { return d * Math.PI / 180; }
  // The point so many km from another along a bearing.
  function along(lat, lon, bearing, km) {
    var d = km / 6371.0088, a = rad(lat), b = rad(bearing);
    var la = Math.asin(Math.sin(a) * Math.cos(d) + Math.cos(a) * Math.sin(d) * Math.cos(b));
    var lo = rad(lon) + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(a), Math.cos(d) - Math.sin(a) * Math.sin(la));
    return [lo * 180 / Math.PI, la * 180 / Math.PI];
  }
  function ring(lat, lon, km) {
    var out = [];
    for (var i = 0; i <= 64; i++) out.push(along(lat, lon, i * 360 / 64, km));
    return out;
  }
  function collection(list) { return { type: 'FeatureCollection', features: list }; }

  // A picture for a marker: an SVG drawn once, at twice its size on the screen.
  function picture(map, id, svg, size) {
    return new Promise(function (ok) {
      var img = new Image(size * 2, size * 2);
      img.onload = function () { if (map.style && !map.hasImage(id)) map.addImage(id, img, { pixelRatio: 2 }); ok(); };
      img.onerror = ok;
      img.src = 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="' + size * 2 + '" height="' + size * 2 + '" viewBox="0 0 32 32">' + svg + '</svg>');
    });
  }
  // fill is a colour as three numbers. The mark on it is white or near black, whichever can be read.
  function badge(colour, mark) {
    var fill = css(colour), ink = colour[0] * 0.3 + colour[1] * 0.59 + colour[2] * 0.11 > 150 ? '#14171c' : '#ffffff';
    return '<rect x="2" y="2" width="28" height="28" rx="6" fill="' + fill + '" stroke="#ffffff" stroke-width="1.6"/><g transform="translate(6.400 6.400) scale(0.8)" fill="none" stroke="' + ink + '" stroke-width="2.200" stroke-linecap="round" stroke-linejoin="round">' + mark + '</g>';
  }
  var PIN = '<path d="M12 21s-6.500-6.200-6.500-11a6.500 6.500 0 0 1 13 0c0 4.800-6.500 11-6.500 11z"/><circle cx="12" cy="10" r="2.300"/>';

  // Up to this many approximate points show how closely they are known. More of them would be one dark blot,
  // so then only the chosen one does.
  var FEW = 6;

  function feature(p, i) {
    if (p && p.type === 'Feature') p = Object.assign({ lon: p.geometry.coordinates[0], lat: p.geometry.coordinates[1], id: p.id }, p.properties);
    var within = Number(p.within || p.uncertainty) || 0, tone = ['ok', 'warn', 'bad', 'heat', 'power'].indexOf(p.tone) >= 0 ? p.tone : '';
    return { point: p, within: within, dot: { type: 'Feature', properties: { n: i, name: String(p.name || ''), icon: 'pin-' + tone, tone: tone, soft: within ? 1 : 0 }, geometry: { type: 'Point', coordinates: [Number(p.lon), Number(p.lat)] } } };
  }

  // ---------- The map ----------

  function create(box, o) {
    o = o || {};
    return library().then(function () {
      var key = 'm' + (++serial), P = window.pmtiles, hooks = [], me = {}, c = palette(box), list = [], spot = null, chosen = null;
      var file = files[key] = { world: new P.PMTiles(HERE + '/tiles/world.pmtiles'), area: null };
      if (getComputedStyle(box).position === 'static') box.style.position = 'relative';
      box.setAttribute('data-dt-gesture', '');        // a swipe on the map does not turn the page

      function area(version) {
        var f = new P.PMTiles(HERE + '/tiles/area.pmtiles' + (version ? '?v=' + version : ''));
        return f.getHeader().then(function (h) { file.area = f; return h; }, function () { file.area = null; return null; });
      }
      function top(h) { return h ? h.maxZoom : OVERVIEW; }

      // version 0 says there is no offline map, which saves asking for it.
      return (o.version === 0 ? Promise.resolve(null) : area(o.version)).then(function (head) {
        var here = o.center || (o.place ? [o.place.lon, o.place.lat] : head ? [head.centerLon, head.centerLat] : [-96, 38]);
        var map = new gl.Map({
          container: box, style: style(key, top(head), c), center: here, zoom: o.zoom == null ? (head ? 10 : 3) : o.zoom, minZoom: 1, maxZoom: 18, maxPitch: 0,
          attributionControl: false, dragRotate: false, pitchWithRotate: false, touchPitch: false, fadeDuration: 0, refreshExpiredTiles: false, crossSourceCollisions: false,
          validateStyle: false, interactive: o.interactive !== false
        });
        map.touchZoomRotate.disableRotation();
        map.keyboard.disableRotation();
        map.on('error', function (ev) { if (ev && ev.error && !/no tile|no such map|abort/i.test(String(ev.error.message || ev.error.name))) console.warn('map:', ev.error.message); });

        var credit = document.createElement('div');
        credit.className = 'ddtmap-credit';
        credit.style.cssText = 'position:absolute;right:0;bottom:0;z-index:2;max-width:100%;padding:2px 6px;font-size:11px;line-height:1.3;pointer-events:none;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
        box.appendChild(credit);
        var extra = [];
        function credits(more) {
          if (more) extra = more.filter(Boolean);
          credit.textContent = [CREDIT].concat(o.credit || [], extra).join('. ');
          credit.style.background = css(c.land, 0.8);
          credit.style.color = css(c.soft);
        }
        credits();

        // The points and the place, drawn above the map and again after each change of theme.
        function own() {
          var jobs = [];
          Object.keys(c.tone).forEach(function (t) { jobs.push(picture(map, 'pin-' + t, badge(c.tone[t], PIN), 30)); });
          return Promise.all(jobs).then(function () {
            if (!map.style || map.getSource('ddt-points')) return;
            var tones = ['match', ['get', 'tone']];
            Object.keys(c.tone).forEach(function (t) { if (t) tones.push(t, css(c.tone[t])); });
            tones.push(css(c.tone['']));
            map.addSource('ddt-soft', { type: 'geojson', data: collection([]) });
            map.addSource('ddt-points', { type: 'geojson', data: collection([]) });
            map.addSource('ddt-place', { type: 'geojson', data: collection([]) });
            map.addLayer({ id: 'ddt-soft', type: 'fill', source: 'ddt-soft', paint: { 'fill-color': tones, 'fill-opacity': 0.14 } });
            map.addLayer({ id: 'ddt-soft-edge', type: 'line', source: 'ddt-soft', paint: { 'line-color': tones, 'line-opacity': 0.55, 'line-width': 1.4, 'line-dasharray': [3, 2] } });
            map.addLayer({ id: 'ddt-points', type: 'symbol', source: 'ddt-points', layout: { 'icon-image': ['get', 'icon'], 'icon-size': ['interpolate', ['linear'], ['zoom'], 9, ['case', ['==', ['get', 'soft'], 1], 0.4, 1], 13, ['case', ['==', ['get', 'soft'], 1], 0.72, 1]], 'icon-allow-overlap': true, 'text-field': ['step', ['zoom'], '', 9, ['case', ['==', ['get', 'soft'], 1], '', ['get', 'name']], 12.5, ['get', 'name']], 'text-font': ['medium'], 'text-size': 12, 'text-offset': [0, 1.4], 'text-anchor': 'top', 'text-optional': true, 'text-max-width': 9 }, paint: { 'icon-opacity': ['case', ['==', ['get', 'soft'], 1], 0.85, 1], 'text-color': css(c.text), 'text-halo-color': css(c.halo, 0.95), 'text-halo-width': 1.6 } });
            map.addLayer({ id: 'ddt-place-ring', type: 'circle', source: 'ddt-place', paint: { 'circle-radius': 14, 'circle-color': css(c.info, 0.25) } });
            map.addLayer({ id: 'ddt-place', type: 'circle', source: 'ddt-place', paint: { 'circle-radius': 6, 'circle-color': css(c.dark ? mix(c.info, c.bg, 0.15) : c.info), 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 2 } });
            draw();
          });
        }
        function draw() {
          if (!map.getSource('ddt-points')) return;
          var got = list.map(feature), rings = got.filter(function (g) { return g.within; });
          if (rings.length > FEW) rings = rings.filter(function (g) { return chosen && Number(g.point.lat) === chosen[0] && Number(g.point.lon) === chosen[1] && String(g.point.name || '') === chosen[2]; });
          map.getSource('ddt-points').setData(collection(got.map(function (g) { return g.dot; })));
          map.getSource('ddt-soft').setData(collection(rings.map(function (g) {
            return { type: 'Feature', properties: { tone: g.dot.properties.tone }, geometry: { type: 'Polygon', coordinates: [ring(Number(g.point.lat), Number(g.point.lon), g.within / 1000)] } };
          })));
          map.getSource('ddt-place').setData(collection(spot ? [{ type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: [spot.lon, spot.lat] } }] : []));
        }
        function dress() { return own().then(function () { hooks.forEach(function (fn) { fn(map, c); }); }); }

        function redraw(h) {
          c = me.colours = palette(box);
          credits();
          map.setStyle(style(key, top(h), c), { diff: false });
          return new Promise(function (ok) { map.once('style.load', function () { dress().then(ok); }); });
        }
        var themed = 0;
        function changed() { clearTimeout(themed); themed = setTimeout(function () { file.head.then(redraw); }, 60); }
        file.head = Promise.resolve(head);
        document.addEventListener('uibroker:change', changed);
        var sized = window.ResizeObserver ? new ResizeObserver(function () { map.resize(); }) : null;
        if (sized) sized.observe(box);

        // What is under a finger. A finger is wide, so look around it; the nearest comes first.
        function under(p, layers, reach) {
          var r = reach || 22, have = layers.filter(function (l) { return map.getLayer(l); });
          if (!have.length) return [];
          return map.queryRenderedFeatures([[p.x - r, p.y - r], [p.x + r, p.y + r]], { layers: have }).map(function (f) {
            var at = f.geometry.type === 'Point' ? map.project(f.geometry.coordinates) : p;
            return { f: f, d: Math.hypot(at.x - p.x, at.y - p.y) };
          }).sort(function (a, b) { return a.d - b.d; }).map(function (x) { return x.f; });
        }
        if (o.onTap) {
          map.on('click', function (ev) {
            var hit = under(ev.point, ['ddt-points'])[0];
            me.choose(hit ? list[hit.properties.n] : null);
            if (hit) o.onTap(list[hit.properties.n]);
          });
        }

        Object.assign(me, {
          map: map, gl: gl, colours: c, area: head, along: along, ring: ring, collection: collection, badge: badge, under: under, credits: credits, css: css, mix: mix,
          picture: function (id, svg, size) { return picture(map, id, svg, size); },
          // Runs now and after each change of theme: add sources and layers of your own here.
          onStyle: function (fn) { hooks.push(fn); if (map.getSource('ddt-points')) fn(map, c); },
          points: function (p) { list = (p && p.features) || p || []; draw(); },
          // The point a person picked: its circle shows how closely it is known. null for none.
          choose: function (p) { var g = p && feature(p).point; chosen = g ? [Number(g.lat), Number(g.lon), String(g.name || '')] : null; draw(); },
          place: function (p) { spot = p; draw(); },
          // A new offline map has been downloaded, or the one there was is gone.
          reload: function (version) { file.area = null; file.head = (version === 0 ? Promise.resolve(null) : area(version)).then(function (h) { me.area = h; return h; }); return file.head.then(function (h) { return redraw(h).then(function () { return h; }); }); },
          fit: function (more) {
            var b = new gl.LngLatBounds();
            list.forEach(function (p) { var q = feature(p).point; b.extend([Number(q.lon), Number(q.lat)]); });
            if (spot) b.extend([spot.lon, spot.lat]);
            if (!b.isEmpty()) map.fitBounds(b, Object.assign({ padding: 50, maxZoom: 13, duration: 0 }, more));
          },
          resize: function () { map.resize(); },
          destroy: function () { document.removeEventListener('uibroker:change', changed); if (sized) sized.disconnect(); delete files[key]; map.remove(); credit.remove(); }
        });
        spot = o.place || null;
        me.points(o.points);
        return new Promise(function (ok) {
          function go() { dress().then(function () { if (o.fit || (o.points && !o.center && o.zoom == null)) me.fit(); ok(me); }); }
          if (map.isStyleLoaded()) go(); else map.once('style.load', go);
        });
      });
    });
  }

  window.DDTMap = { create: create, along: along, credit: CREDIT };
})();
