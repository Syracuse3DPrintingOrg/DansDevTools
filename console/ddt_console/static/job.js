(function () {
  const log = document.getElementById("log");
  const badge = document.getElementById("state");
  const words = { ok: ["success", "Done"], failed: ["danger", "Failed"], running: ["info", "Running"], queued: ["", "Pending"] };
  if (!log) return;
  async function poll() {
    try {
      const res = await fetch("/ddt/jobs/" + log.dataset.job + "/status", { cache: "no-store" });
      if (res.ok) {
        const j = await res.json();
        // Follow the end of the log only if the reader is already there.
        const atEnd = log.scrollHeight - log.scrollTop - log.clientHeight < 24;
        log.textContent = j.log;
        if (atEnd) log.scrollTop = log.scrollHeight;
        const w = words[j.state] || ["", j.state];
        badge.textContent = w[1];
        badge.className = "badge" + (w[0] ? " badge-" + w[0] : "");
        if (j.state === "ok" || j.state === "failed") return;
      }
    } catch (e) { /* try again */ }
    setTimeout(poll, 1500);
  }
  log.scrollTop = log.scrollHeight;
  if (log.dataset.state === "queued" || log.dataset.state === "running") poll();
})();
