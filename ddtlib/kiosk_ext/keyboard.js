/* The on-screen keyboard of a DDT device's screen.

   cage has no place for a separate keyboard program, so each page draws its
   own: along the bottom, typing into the box that has the focus. It opens when
   a finger puts the focus in a text box and closes when the focus leaves, on
   Hide, or when a real keyboard or a barcode scanner types.

   While it is open --ddt-keyboard on <html> holds its height, and <html> carries
   data-ddt-keyboard: the DDT touch frame ends above it, and other pages get room to scroll. */
(function () {
  'use strict';

  var ROWS = {
    abc: ['1234567890', 'qwertyuiop', 'asdfghjkl', '\u21e7zxcvbnm\u232b'],
    sym: ['1234567890', '@#$%&*-+=/', '_()[]{}<>|', '\u21e7!"\':;?~\\^\u232b'],
    num: ['789', '456', '123', '.0\u232b']
  };
  var TEXT = /^(text|search|url|tel|email|password|number|)$/i;
  var box = null, host = null, pad = null, layer = 'abc', shift = 0, raw = null, was = '';
  var lastTouch = 0, touched = null, lastKey = 0, closedFor = null, spacer = null, watch = 0;

  // The element with the focus, looked for inside web components too.
  function active() {
    var e = document.activeElement;
    while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement;
    return e;
  }
  function typable(e) {
    if (!e || e.disabled || e.readOnly || e.inputMode === 'none') return false;
    if (e.tagName === 'TEXTAREA') return true;
    return e.tagName === 'INPUT' && TEXT.test(e.getAttribute('type') || '');
  }
  function numeric(e) {
    return e.type === 'number' || e.type === 'tel' || /^(numeric|decimal|tel)$/.test(e.inputMode || '');
  }

  var CSS = ':host{all:initial;position:fixed;left:0;right:0;bottom:0;z-index:2147483000;display:block;' +
    'font:600 20px/1 system-ui,sans-serif;-webkit-user-select:none;user-select:none;touch-action:none}' +
    '.kb{box-sizing:border-box;width:100%;padding:6px 8px 8px;background:var(--kb-bg);border-top:1px solid var(--kb-line);color:var(--kb-ink)}' +
    '.row{display:flex;justify-content:center;gap:6px;margin-top:6px}' +
    '.k{flex:1 1 0;max-width:11%;height:50px;display:flex;align-items:center;justify-content:center;background:var(--kb-key);border:1px solid var(--kb-line);border-radius:4px}' +
    '.k.on,.k:active{background:var(--kb-hit);color:var(--kb-hit-ink)}' +
    '.k.wide{flex-grow:1.6;max-width:18%}.k.space{flex-grow:6;max-width:none}.k.go{background:var(--kb-hit);color:var(--kb-hit-ink)}.k.word{font-size:16px}' +
    '.num{max-width:460px;margin:0 auto}.num .k{max-width:none;height:54px;font-size:24px}';

  function colours() {
    // The page's own theme when it has UIBroker's, a dark grey when it does not.
    var s = getComputedStyle(document.documentElement);
    function v(n, d) { return (s.getPropertyValue(n) || '').trim() || d; }
    host.style.setProperty('--kb-bg', v('--card', '#1b1d21'));
    host.style.setProperty('--kb-key', v('--secondary', '#2b2f36'));
    host.style.setProperty('--kb-ink', v('--foreground', '#f2f4f7'));
    host.style.setProperty('--kb-line', v('--border', '#3a3f47'));
    host.style.setProperty('--kb-hit', v('--primary', '#3b82f6'));
    host.style.setProperty('--kb-hit-ink', v('--primary-foreground', '#ffffff'));
  }

  function build() {
    host = document.createElement('ddt-keyboard');
    var root = host.attachShadow({ mode: 'closed' });
    // A constructed sheet, so a page's own rules about styles do not apply to it.
    var sheet = new CSSStyleSheet();
    sheet.replaceSync(CSS);
    root.adoptedStyleSheets = [sheet];
    pad = document.createElement('div');
    pad.className = 'kb';
    root.appendChild(pad);
    // Nothing here may take the focus from the text box.
    root.addEventListener('touchstart', function (ev) { ev.preventDefault(); ev.stopPropagation(); }, { passive: false });
    root.addEventListener('mousedown', function (ev) { ev.preventDefault(); ev.stopPropagation(); });
    root.addEventListener('pointerdown', down);
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (n) { root.addEventListener(n, up); });
  }

  function key(label, act, cls) {
    var k = document.createElement('div');
    k.className = 'k ' + (cls || '');
    k.setAttribute('role', 'button');
    k.textContent = label;
    k.dataset.act = act;
    return k;
  }
  function draw() {
    pad.textContent = '';
    var num = layer === 'num';
    pad.className = 'kb' + (num ? ' num' : '');
    ROWS[layer].forEach(function (chars) {
      var row = document.createElement('div');
      row.className = 'row';
      Array.from(chars).forEach(function (c) {
        if (c === '\u21e7') row.appendChild(layer === 'abc' ? key('\u21e7', 'shift', 'wide' + (shift ? ' on' : '')) : key('', 'none', 'wide'));
        else if (c === '\u232b') row.appendChild(key('\u232b', 'back', num ? '' : 'wide'));
        else row.appendChild(key(shift && layer === 'abc' ? c.toUpperCase() : c, 'type'));
      });
      pad.appendChild(row);
    });
    var last = document.createElement('div');
    last.className = 'row';
    if (num) {
      last.appendChild(key('\u2212', 'minus'));
      last.appendChild(key('ABC', 'abc', 'word'));
      last.appendChild(key('Hide', 'hide', 'word'));
      last.appendChild(key('Done', 'enter', 'go word'));
    } else {
      last.appendChild(key(layer === 'abc' ? '#+=' : 'ABC', layer === 'abc' ? 'sym' : 'abc', 'wide word'));
      last.appendChild(key(box && box.type === 'email' ? '@' : ',', 'type'));
      last.appendChild(key('\u2190', 'left'));
      last.appendChild(key('Space', 'space', 'space word'));
      last.appendChild(key('\u2192', 'right'));
      last.appendChild(key('.', 'type'));
      last.appendChild(key('Hide', 'hide', 'wide word'));
      last.appendChild(key(box && box.tagName === 'TEXTAREA' ? 'Return' : 'Done', 'enter', 'wide go word'));
    }
    pad.appendChild(last);
  }

  var repeat = 0;
  function down(ev) {
    var k = ev.target && ev.target.closest && ev.target.closest('.k');
    if (!k) return;
    k.classList.add('on');
    act(k.dataset.act, k.textContent);
    if (k.dataset.act === 'back' || k.dataset.act === 'left' || k.dataset.act === 'right') {
      clearTimeout(repeat);
      var n = 0;
      (function again() { repeat = setTimeout(function () { act(k.dataset.act); again(); }, n++ ? 60 : 420); })();
    }
    setTimeout(function () { k.classList.remove('on'); }, 120);
  }
  function up() { clearTimeout(repeat); }

  function fire(name) { box.dispatchEvent(new Event(name, { bubbles: true, composed: true })); }
  function ranged() { try { return box.selectionStart !== null; } catch (e) { return false; } }

  // A number box throws away what is not a number yet ("-", "1."), so what was typed is kept here.
  function setRaw(t) {
    raw = t;
    var probe = document.createElement('input');
    probe.type = 'number';
    for (var n = t.length; n >= 0; n--) {
      probe.value = t.slice(0, n);
      if (probe.value !== '' || !n) { box.value = t.slice(0, n); break; }
    }
    fire('input');
  }
  function put(text) {
    if (!box) return;
    if (active() !== box) box.focus({ preventScroll: true });
    if (ranged()) {
      var a = box.selectionStart, b = box.selectionEnd;
      if (box.maxLength >= 0 && box.value.length - (b - a) + text.length > box.maxLength) return;
      box.setRangeText(text, a, b, 'end');
      fire('input');
    } else setRaw((raw === null ? box.value : raw) + text);
  }
  function erase() {
    if (!ranged()) { setRaw((raw === null ? box.value : raw).slice(0, -1)); return; }
    var a = box.selectionStart, b = box.selectionEnd;
    if (a === b && !a) return;
    box.setRangeText('', a === b ? a - 1 : a, b, 'end');
    fire('input');
  }
  function settle() { if (box && box.value !== was) { was = box.value; fire('change'); } }

  function act(what, label) {
    if (!box) return;
    if (what === 'type') { put(label); if (shift === 1) { shift = 0; draw(); } }
    else if (what === 'space') put(' ');
    else if (what === 'back') erase();
    else if (what === 'minus') { var t = raw === null ? box.value : raw; if (ranged()) put('-'); else setRaw(t.charAt(0) === '-' ? t.slice(1) : '-' + t); }
    else if (what === 'shift') { shift = (shift + 1) % 3; draw(); }
    else if (what === 'abc' || what === 'sym') { layer = what; draw(); room(); }
    else if (what === 'left' || what === 'right') {
      if (ranged()) { var p = Math.max(0, Math.min(box.value.length, box.selectionStart + (what === 'left' ? -1 : 1))); box.setSelectionRange(p, p); }
    } else if (what === 'hide') { closedFor = box; settle(); close(); }
    else if (what === 'enter') enter();
  }
  function enter() {
    if (box.tagName === 'TEXTAREA') { put('\n'); return; }
    settle();
    var e = box, go = true;
    ['keydown', 'keypress', 'keyup'].forEach(function (n) {
      if (!e.dispatchEvent(new KeyboardEvent(n, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, composed: true, cancelable: true }))) go = false;
    });
    var form = e.form;
    if (go && form) {
      var submit = form.querySelector('button:not([type]), button[type="submit"], input[type="submit"]');
      if (submit) { if (!submit.disabled) submit.click(); } else if (form.querySelectorAll('input:not([type="hidden"])').length === 1) form.requestSubmit();
    }
    closedFor = e;
    e.blur();
    close();
  }

  // Make room, and bring the box into it.
  function room() {
    if (!box) return;
    var h = host.getBoundingClientRect().height;
    document.documentElement.style.setProperty('--ddt-keyboard', h + 'px');
    document.documentElement.setAttribute('data-ddt-keyboard', '');
    if (!document.querySelector('.dt')) {
      if (!spacer) { spacer = document.createElement('div'); spacer.setAttribute('aria-hidden', 'true'); document.body.appendChild(spacer); }
      spacer.style.height = h + 'px';
    }
    var b = box;
    setTimeout(function () {
      if (b !== box) return;
      b.scrollIntoView({ block: 'center' });
      var over = b.getBoundingClientRect().bottom + 12 - (window.innerHeight - h);
      if (over > 0) window.scrollBy(0, over);
    }, 60);
  }

  function open(e) {
    if (!host) build();
    if (box && box !== e) settle();
    box = e; raw = null; was = e.value;
    layer = numeric(e) ? 'num' : 'abc';
    shift = 0;
    if (!host.isConnected) document.documentElement.appendChild(host);
    colours();
    draw();
    room();
    clearInterval(watch);
    watch = setInterval(function () {
      var a = active();
      if (!box || (a === box && box.isConnected && box.getClientRects().length)) return;
      if (typable(a) && Date.now() - lastTouch < 1500) open(a); else { settle(); close(); }
    }, 300);
  }
  function close() {
    clearInterval(watch);
    clearTimeout(repeat);
    if (host && host.isConnected) host.remove();
    if (spacer) { spacer.remove(); spacer = null; }
    document.documentElement.style.removeProperty('--ddt-keyboard');
    document.documentElement.removeAttribute('data-ddt-keyboard');
    box = null;
  }

  function consider(e) {
    if (!typable(e)) return;
    if (Date.now() - lastTouch > 1500) return;              // not a finger's doing
    if (Date.now() - lastKey < 1500 && touched !== e) return;  // a scanner is typing
    if (e !== box) open(e);
  }
  window.addEventListener('touchstart', function (ev) {
    lastTouch = Date.now();
    touched = ev.composedPath()[0];
    closedFor = null;
  }, { passive: true, capture: true });
  window.addEventListener('focusin', function () { setTimeout(function () { consider(active()); }, 0); }, true);
  // A tap on the box that already has the focus opens it again.
  window.addEventListener('touchend', function () { setTimeout(function () { var a = active(); if (a === touched && !box && a !== closedFor) consider(a); }, 30); }, { passive: true, capture: true });
  window.addEventListener('keydown', function (ev) {
    if (!ev.isTrusted) return;
    lastKey = Date.now();
    if (box) { settle(); close(); }
  }, true);
  window.addEventListener('resize', function () { if (box) room(); });
})();
