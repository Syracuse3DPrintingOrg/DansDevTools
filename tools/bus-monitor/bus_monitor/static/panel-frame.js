/* One frame taken apart: its fields with what each means, and the bytes coloured by field. */
(function () {
  'use strict';
  var BM = window.BM, T = BM.T, el = T.el, esc = T.esc;

  // The bytes as hex, sixteen a row, coloured by the part they belong to.
  // pick(i) is told which part was tapped. Returns {light(i)} to mark one part.
  BM.hexView = function (box, hex, parts, pick) {
    var bytes = hex ? hex.split(' ') : [], of = [];
    parts.forEach(function (p, i) { if (p.at) for (var k = p.at[0]; k < p.at[1]; k++) of[k] = i; });
    var h = el('div', 'bm-hex dt-num'), n = 0, colour = {};
    parts.forEach(function (p, i) { if (p.at) colour[i] = p.tone === 'bad' ? 'bm-cbad' : 'bm-c' + (n++ % 6); });
    bytes.forEach(function (b, k) {
      var i = of[k], ascii = parseInt(b, 16);
      var s = el('button', 'bm-byte ' + (i == null ? '' : colour[i]) + (of[k - 1] !== i ? ' bm-first' : '') + (of[k + 1] !== i ? ' bm-last' : ''),
        '<b>' + b + '</b><small>' + (ascii > 32 && ascii < 127 ? esc(String.fromCharCode(ascii)) : '&middot;') + '</small>');
      s.type = 'button';
      if (i != null) s.dataset.part = i;
      s.title = 'Byte ' + (k + 1) + (i == null ? '' : ', ' + parts[i].label);
      s.onclick = function () { if (i != null) pick(i); };
      h.appendChild(s);
    });
    box.appendChild(h);
    return { colour: colour, light: function (i) {
      Array.prototype.forEach.call(h.children, function (s) { s.classList.toggle('bm-off', i !== null && s.dataset.part !== String(i)); });
      var first = h.querySelector('[data-part="' + i + '"]');
      if (first) first.scrollIntoView({ block: 'nearest' });
    } };
  };

  function draw(body, page, fr) {
    body.innerHTML = '';
    page.title(fr.kind === 'write' ? 'What Was Sent' : fr.damaged ? 'Damaged Frame' : fr.faults.length ? 'Frame with a Fault' : fr.kind === 'frame' ? 'Frame' : 'Event');
    page.tools([{ icon: 'down', label: 'Older', text: 'Older', disabled: !fr.older, run: function () { go(body, page, fr.older); } },
      { icon: 'up', label: 'Newer', text: 'Newer', disabled: !fr.newer, run: function () { go(body, page, fr.newer); } }]);
    var wrap = el('div', 'bm-two'), left = el('div', 'bm-side dt-scroll'), right = el('div', 'bm-side dt-scroll');
    wrap.appendChild(left); wrap.appendChild(right);
    body.appendChild(wrap);
    left.appendChild(el('p', 'bm-lead', esc(fr.words)));
    left.appendChild(el('p', 'dt-help', esc(fr.name + ', ' + BM.clock(fr.ts, true) + (fr.simulated ? '. Simulated.' : ''))));
    fr.faults.forEach(function (x) {
      var b = T.item({ icon: 'alert', tone: 'bad', title: x.title, text: x.means, run: function () { BM.openFault(fr.source, x.fault); } });
      b.classList.add('bm-card', 'bm-faultcard');
      left.appendChild(b);
    });
    var lit = null, table = el('div', 'bm-parts'), hex = null;
    function pick(i) {
      lit = lit === i ? null : i;
      if (hex) hex.light(lit);
      Array.prototype.forEach.call(table.children, function (r, k) { r.classList.toggle('bm-lit', k === lit); });
      if (lit !== null) table.children[lit].scrollIntoView({ block: 'nearest' });
    }
    if (fr.bytes) {
      var p = BM.panel(BM.count(fr.size, 'Byte') + (fr.cut ? ', the first 1024 shown' : ''));
      left.appendChild(p);
      hex = BM.hexView(p.body, fr.bytes, fr.parts, pick);
      p.body.appendChild(el('p', 'dt-help', 'Tap a field to see its bytes, or a byte to see its field.'));
    }
    fr.parts.forEach(function (x, i) {
      var r = el('button', 'bm-part' + (x.tone ? ' dt-' + x.tone : ''), '<i class="' + (hex && hex.colour[i] || 'bm-cnone') + '"></i>' +
        '<span><b>' + esc(x.label) + '</b>' + (x.means ? '<small>' + esc(x.means) + '</small>' : '') + '</span><span class="dt-num bm-val">' + esc(x.value) + '</span>');
      r.type = 'button';
      r.disabled = !x.at;
      r.onclick = function () { pick(i); };
      table.appendChild(r);
    });
    if (fr.parts.length) right.appendChild(table);
    else right.appendChild(el('p', 'dt-help', 'There is nothing more to this one.'));
  }
  function go(body, page, id) {
    return T.api('/api/frame/' + id).then(function (fr) { if (page.open()) draw(body, page, fr); }).catch(function (e) {
      if (!body.children.length) page.close();
      BM.fail(e);
    });
  }
  BM.openFrame = function (id) { BM.f.open('Frame', function (body, page) { go(body, page, id); }, { fill: true }); };
})();
