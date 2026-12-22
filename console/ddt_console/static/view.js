(function () {
  "use strict";
  const frame = document.getElementById("tool"), full = document.getElementById("fs"), show = document.getElementById("show");
  if (full && frame) full.addEventListener("click", function () { if (frame.requestFullscreen) frame.requestFullscreen(); });
  // A press inside the tool closes a menu of the console's.
  window.addEventListener("blur", function () {
    document.querySelectorAll("details.menu[open]").forEach(function (m) { if (!m.contains(document.activeElement)) m.open = false; });
  });
  if (show) show.addEventListener("click", async function () {
    show.disabled = true;
    let said = "Not shown";
    try {
      const res = await fetch(show.dataset.to, { method: "POST", headers: { accept: "application/json" },
        body: new URLSearchParams({ tool: show.dataset.tool }) });
      if (res.ok) said = "On the Screen";
    } catch (e) { /* the button says so */ }
    show.textContent = said;
    setTimeout(function () { show.textContent = "Show on Device Screen"; show.disabled = false; }, 3000);
  });
})();
