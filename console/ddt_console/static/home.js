// A device's Home, live: each tile's line, what the screen shows, notifications and what is plugged in.
(function () {
  "use strict";
  const home = document.getElementById("home");
  const slug = home && home.dataset.device;
  if (!slug || home.dataset.online !== "1") return;
  const el = (id) => document.getElementById(id);
  const names = {};
  home.querySelectorAll(".app-tile").forEach(function (t) { names[t.dataset.tool] = t.querySelector("b").firstChild.textContent.trim(); });
  let pinned = "";

  function make(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function put(e, text) { if (e && e.textContent !== text) e.textContent = text; }
  function bytes(n) {
    if (typeof n !== "number") return "--";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (n >= 1000 && i < 4) { n /= 1000; i++; }
    return n.toFixed(n < 10 && i ? 1 : 0) + " " + units[i];
  }
  function ago(t) {
    const s = Date.now() / 1000 - t;
    if (!(s > 90)) return "just now";
    return s < 5400 ? Math.round(s / 60) + " min ago" : s < 129600 ? Math.round(s / 3600) + " h ago" : Math.round(s / 86400) + " days ago";
  }

  function tiles(tools) {
    home.querySelectorAll(".app-tile").forEach(function (t) {
      const now = tools[t.dataset.tool];
      if (!now || t.classList.contains("is-off")) return;
      const line = now.up ? now.line : { text: "Not answering", tone: "bad", badge: "" };
      if (!line) return;
      if (line.text) put(t.querySelector("[data-line]"), line.text);
      const mark = t.querySelector("[data-mark]");
      mark.className = "mark" + (line.tone === "bad" || line.tone === "warn" ? " mark-" + line.tone : "");
      put(mark, line.badge || "");
    });
  }
  // The device's own pins, once somebody chose them there.
  function pins(list) {
    const row = document.querySelector("#s-pinned .tiles");
    if (!list || !row || JSON.stringify(list) === pinned) return;
    pinned = JSON.stringify(list);
    const found = list.map((n) => home.querySelector('section:not(#s-pinned) .app-tile[data-tool="' + CSS.escape(n) + '"]')).filter(Boolean);
    row.replaceChildren(...found.map((t) => t.cloneNode(true)));
    row.parentNode.dataset.n = Math.min(found.length, 8);
    row.parentNode.hidden = !found.length;
  }
  function notices(items) {
    const box = el("notices"), count = el("notice-count");
    if (!box) return;
    count.hidden = !items.length;
    count.textContent = items.length;
    box.replaceChildren(...items.slice(0, 8).map(function (n) {
      const row = make("div", "side-row" + (n.tone ? " tone-" + n.tone : ""));
      row.append(make("b", "", n.title), make("small", "", n.text));
      row.append(make("small", "hint", [names[n.tool], n.time ? ago(n.time) : ""].filter(Boolean).join(", ")));
      return row;
    }));
    if (!items.length) box.append(make("span", "hint", "None"));
  }
  function gear(items) {
    el("gear").replaceChildren(...items.map(function (g) {
      const row = make("div", "side-row");
      row.append(make("b", "", g.name || g.usb));
      const links = make("div", "actions");
      g.tools.filter((t) => names[t.tool]).slice(0, 3).forEach(function (t) {
        const a = make("a", "btn btn-sm", t.title);
        a.href = "/ddt/view/" + slug + "/" + t.tool;
        links.append(a);
      });
      if (links.childNodes.length) row.append(links);
      return row;
    }));
    if (!items.length) el("gear").append(make("span", "hint", "Nothing on USB"));
  }
  function vitals(v) {
    const box = el("vitals");
    if (!box || !v) return;
    const say = { cpu: v.cpu === null ? "--" : Math.round(v.cpu) + " %", temp: v.temp === null ? "--" : Math.round(v.temp) + " °C",
      memory: bytes(v.memory[0]), disk: bytes(v.disk[0]) };
    box.querySelectorAll("[data-v]").forEach(function (e) { put(e, say[e.dataset.v]); });
    box.hidden = false;
  }

  let last = "";
  async function look() {
    if (!document.hidden) {
      const problem = el("live-problem");
      try {
        const res = await fetch("/ddt/devices/" + slug + "/live", { cache: "no-store" });
        if (!res.ok) throw new Error("The console answered with HTTP " + res.status + ".");
        const d = await res.json();
        tiles(d.tools);
        if (d.launcher) {
          pins(d.pinned);
          put(el("on-screen"), d.screen ? names[d.screen] || d.screen : "Home Screen");
          if (el("show-home")) el("show-home").disabled = !d.screen;
          vitals(d.vitals);
          const now = JSON.stringify([d.notices, d.gear]);
          if (now !== last && d.notices) { last = now; notices(d.notices); gear(d.gear); }
        }
        problem.textContent = d.problem || "";
      } catch (err) {
        problem.textContent = "Live readings stopped. " + err.message;
      }
      problem.hidden = !problem.textContent;
    }
    setTimeout(look, 5000);
  }
  look();
})();
