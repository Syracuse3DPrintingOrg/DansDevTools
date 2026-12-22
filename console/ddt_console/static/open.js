// Loaded first in every tool page the console shows. A tool asks for /api/state;
// through the console that is /open/<device>/<tool>/api/state. Without this two
// tools open at once would answer for each other.
(function () {
  "use strict";
  const pre = document.currentScript && document.currentScript.dataset.prefix;
  if (!pre || window.__ddtOpen) return;
  window.__ddtOpen = pre;

  function own(u) {
    if (u === null || u === undefined) return u;
    const s = String(u);
    if (!s || /^(#|\?|(?:data|blob|javascript|about|mailto|tel):)/i.test(s)) return u;
    let x;
    try { x = new URL(s, document.baseURI); } catch (e) { return u; }
    if (x.host !== location.host || !/^(https?|wss?):$/.test(x.protocol)) return u;
    if (x.pathname === pre || x.pathname.startsWith(pre + "/")) return u;
    const path = pre + x.pathname + x.search + x.hash;
    return x.protocol[0] === "w" ? x.protocol + "//" + x.host + path : path;
  }

  const ask = window.fetch;
  window.fetch = function (what, how) {
    if (what instanceof Request) {
      const to = own(what.url);
      return ask.call(this, to === what.url ? what : new Request(to, what), how);
    }
    return ask.call(this, own(what), how);
  };
  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) { return open.call(this, method, own(url), ...rest); };
  if (navigator.sendBeacon) {
    const beacon = navigator.sendBeacon;
    navigator.sendBeacon = function (url, data) { return beacon.call(navigator, own(url), data); };
  }
  ["WebSocket", "EventSource", "Worker", "SharedWorker"].forEach(function (name) {
    if (!window[name]) return;
    window[name] = new Proxy(window[name], {
      construct(target, args, made) {
        args[0] = own(args[0]);
        return Reflect.construct(target, args, made === window[name] ? target : made);
      }
    });
  });
  ["pushState", "replaceState"].forEach(function (name) {
    const was = history[name];
    history[name] = function (state, title, url) { return was.call(history, state, title, own(url)); };
  });
  const popup = window.open;
  window.open = function (url, ...rest) { return popup.call(window, own(url), ...rest); };
  // One worker would answer for every tool behind this address.
  if (navigator.serviceWorker) navigator.serviceWorker.register = () => Promise.reject(new Error("Not through the console"));

  [["HTMLImageElement", "src"], ["HTMLScriptElement", "src"], ["HTMLIFrameElement", "src"], ["HTMLMediaElement", "src"],
    ["HTMLSourceElement", "src"], ["HTMLLinkElement", "href"], ["HTMLAnchorElement", "href"], ["HTMLFormElement", "action"]]
    .forEach(function (pair) {
      const proto = window[pair[0]] && window[pair[0]].prototype;
      const d = proto && Object.getOwnPropertyDescriptor(proto, pair[1]);
      if (d && d.set) Object.defineProperty(proto, pair[1], { ...d, set(v) { d.set.call(this, own(v)); } });
    });
  const put = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    return put.call(this, name, /^(src|href|action|poster)$/i.test(name) ? own(value) : value);
  };
})();
