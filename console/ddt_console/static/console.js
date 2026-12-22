// What every page of the console shares: menus that close, filters, logs and Search.
(function () {
  "use strict";

  document.addEventListener("click", function (ev) {
    document.querySelectorAll("details.menu[open]").forEach(function (m) { if (!m.contains(ev.target)) m.open = false; });
  });
  // A stopped tool's tile offers its menu, where Start is.
  document.querySelectorAll(".app-tile.is-off .app-link").forEach(function (a) {
    a.addEventListener("click", function (ev) {
      const menu = a.parentNode.querySelector("details.menu");
      if (!menu || ev.ctrlKey || ev.metaKey) return;
      ev.preventDefault();
      ev.stopPropagation();
      menu.open = true;
      menu.querySelector(".menu-item").focus();
    });
  });

  document.querySelectorAll("[data-filter]").forEach(function (input) {
    input.addEventListener("input", function () {
      const words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
      document.querySelectorAll(input.dataset.filter).forEach(function (x) {
        x.hidden = !words.every((w) => (x.dataset.find || "").includes(w));
      });
      document.querySelectorAll("[data-group]").forEach(function (g) {
        g.hidden = !g.querySelector("[data-find]:not([hidden])");
      });
    });
  });

  // Copy: the clipboard needs https, so over plain http the text is selected and copied the old way.
  document.querySelectorAll("[data-copy]").forEach(function (b) {
    b.addEventListener("click", async function () {
      const from = document.querySelector(b.dataset.copy);
      let done = false;
      try {
        if (navigator.clipboard) { await navigator.clipboard.writeText(from.textContent); done = true; }
      } catch (e) { /* the old way */ }
      if (!done) {
        getSelection().selectAllChildren(from);
        done = document.execCommand("copy");
      }
      b.textContent = done ? "Copied" : "Press Ctrl+C";
    });
  });

  document.querySelectorAll("pre[data-end]").forEach(function (p) { p.scrollTop = p.scrollHeight; });

  const box = document.getElementById("search");
  const text = document.getElementById("search-text");
  const list = document.getElementById("search-list");
  const button = document.getElementById("search-open");
  if (!box || !button) return;
  let items = null, at = 0;

  function draw() {
    const words = text.value.toLowerCase().split(/\s+/).filter(Boolean);
    const title = (x) => words.every((w) => x.title.toLowerCase().includes(w));
    const found = (items || []).filter((x) => words.every((w) => (x.title + " " + x.text).toLowerCase().includes(w)));
    found.sort((a, b) => title(b) - title(a));
    list.textContent = "";
    at = 0;
    found.slice(0, 40).forEach(function (x, i) {
      const a = document.createElement("a");
      a.href = x.href;
      a.className = "search-row" + (i ? "" : " is-at");
      const pic = document.createElement(x.icon ? "img" : "span");
      pic.className = "logo small" + (x.icon ? "" : " own");
      if (x.icon) { pic.src = x.icon; pic.alt = ""; }
      const words = document.createElement("span");
      words.className = "face-text";
      const b = document.createElement("b"), s = document.createElement("small");
      b.textContent = x.title;
      s.textContent = x.text;
      words.append(b, s);
      a.append(pic, words);
      list.append(a);
    });
    if (!found.length) {
      const p = document.createElement("p");
      p.className = "hint";
      p.textContent = items ? "Nothing by that name." : "Reading";
      list.append(p);
    }
  }
  function open() {
    if (box.open) return;
    box.showModal();
    text.select();
    draw();
    fetch("/ddt/search.json", { cache: "no-store" }).then((r) => r.json()).then(function (d) { items = d.items; draw(); })
      .catch(function () { items = []; draw(); });
  }
  button.addEventListener("click", open);
  text.addEventListener("input", draw);
  text.addEventListener("keydown", function (ev) {
    const rows = list.querySelectorAll(".search-row");
    if (ev.key === "Enter" && rows[at]) { ev.preventDefault(); location.href = rows[at].href; }
    if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp" || !rows.length) return;
    ev.preventDefault();
    rows[at].classList.remove("is-at");
    at = (at + (ev.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length;
    rows[at].classList.add("is-at");
    rows[at].scrollIntoView({ block: "nearest" });
  });
  box.addEventListener("click", function (ev) { if (ev.target === box) box.close(); });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName) && !ev.ctrlKey && !ev.metaKey) { ev.preventDefault(); open(); }
  });
})();
